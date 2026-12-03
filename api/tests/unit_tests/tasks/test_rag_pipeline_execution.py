from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import datetime

import pytest
from flask import Flask
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.pipeline.pipeline_config_manager import PipelineConfig
from core.app.entities.app_invoke_entities import InvokeFrom, RagPipelineGenerateEntity, UserFrom
from core.app.entities.rag_pipeline_invoke_entities import RagPipelineInvokeEntity
from models.dataset import Document, DocumentPipelineExecutionLog, Pipeline, PipelineDelivery
from models.enums import DocumentCreatedFrom, IndexingStatus
from models.model import AppMode
from models.workflow import WorkflowType
from repositories.knowledge.document_repository import SQLAlchemyDocumentRepository, adopt_pipeline_delivery
from repositories.knowledge.pipeline_query_repository import queued_pipeline_version
from services.errors.rag_pipeline import PipelineNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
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
        ("ambiguous-old-envelope", IndexingStatus.WAITING),
    ],
)
def test_worker_rejection_resolves_only_the_owned_attempt(
    case: str, expected: IndexingStatus, app: Flask, sqlite_session_factory: sessionmaker[Session]
) -> None:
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

    def execution_log() -> DocumentPipelineExecutionLog:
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
            session.add(PipelineDelivery(id=log.id, payload={}, due_at=datetime(2020, 1, 1)))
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
            assert session.get(PipelineDelivery, log.id) is None
        if case == "membership-revoked":
            _, queued = queued_pipeline_version(session, config.tenant_id, "pipe", "queued")
            assert queued.id == "queued"


@pytest.mark.parametrize(
    ("failure", "historical"),
    [
        (ConnectionError, True),
        (KnowledgeIndexingLockBusyError, True),
        (KnowledgeIndexingLeaseLostError, True),
        (None, True),
        (KnowledgeIndexingLockBusyError, False),
        (InterruptedError, False),
        (SQLAlchemyError, False),
        (IndexingStatus.PARSING, False),
        (IndexingStatus.PARSING, True),
    ],
)
@pytest.mark.parametrize("recovery_enabled", [True, False])
def test_replacement_claim_failure_preserves_recovery_or_allows_manual_retry(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    failure: type[Exception] | IndexingStatus | None,
    historical: bool,
    recovery_enabled: bool,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(ENABLE_PIPELINE_DELIVERY_RECOVERY=recovery_enabled)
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
        inputs={"default": "prepared"} if historical and failure is not None else {},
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
        doc.created_from = DocumentCreatedFrom.RAG_PIPELINE
        doc.data_source_info = '{"url":"old","_pending_upload_cleanup_ids":["untrusted"]}'
        doc.pipeline_upload_cleanup_ids = {"segments": ["old-image"]}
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
        if failure == IndexingStatus.PARSING:
            doc.data_source_info = log.datasource_info
            doc.indexing_status = IndexingStatus.PARSING
        if not historical:
            # A recovery-disabled producer queued a tagged envelope without a delivery row.
            job.execution_log_id = doc.pipeline_execution_log_id = log.id
            doc.indexing_status = (
                IndexingStatus.PARSING if failure == IndexingStatus.PARSING else IndexingStatus.WAITING
            )
            doc.data_source_info = log.datasource_info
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
        def assert_owned(self) -> None:
            if failure is KnowledgeIndexingLeaseLostError:
                raise KnowledgeIndexingLeaseLostError

    class Deliveries:
        @contextmanager
        def hold(self, document_id: str) -> Generator[Lease]:
            assert document_id == "document-1"
            if failure in (KnowledgeIndexingLeaseLostError, InterruptedError):
                yield Lease()
            else:
                assert isinstance(failure, type)
                raise failure

    class InterruptedPipeline:
        def execute(self, **_kwargs: object) -> None:
            raise InterruptedError("worker stopped after claim")

    class Knowledge:
        pipeline_deliveries = Deliveries()
        pipeline_generator = InterruptedPipeline()

    class Services:
        knowledge = Knowledge()

    monkeypatch.setattr(execution, "application_services", Services)
    if failure is SQLAlchemyError:

        def unavailable(*_args: object) -> None:
            raise SQLAlchemyError("workflow query lost its connection")

        monkeypatch.setattr(execution, "queued_pipeline_version", unavailable)
    if failure is None:
        run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
        with sqlite_session_factory() as session:
            assert session.get_one(Document, "document-1").indexing_status == IndexingStatus.ERROR
            assert session.get(PipelineDelivery, marker) is None
        return
    if failure in (KnowledgeIndexingLockBusyError, IndexingStatus.PARSING):
        run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
    else:
        assert isinstance(failure, type)
        with pytest.raises(failure):
            run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
    with sqlite_session_factory() as session:
        doc = session.get_one(Document, "document-1")
        if failure in (InterruptedError, IndexingStatus.PARSING):
            assert doc.indexing_status == IndexingStatus.PARSING
        else:
            assert doc.indexing_status == (IndexingStatus.WAITING if recovery_enabled else IndexingStatus.ERROR)
        assert doc.pipeline_execution_log_id == marker
        assert doc.data_source_info_dict == {"url": "new"}
        assert doc.pipeline_upload_cleanup_ids == {"segments": ["old-image"]}
        if recovery_enabled or (historical and failure == IndexingStatus.PARSING):
            assert session.get_one(PipelineDelivery, marker).payload["execution_log_id"] == marker
        else:
            assert session.get(PipelineDelivery, marker) is None
    if recovery_enabled and failure in (InterruptedError, IndexingStatus.PARSING):
        ref = DatasetRef(config.tenant_id, entity.dataset_id).document("document-1")
        repo = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
        assert not repo.recover_pipeline_delivery(ref, marker)
        with sqlite_session_factory() as session:
            assert session.get_one(Document, ref.document_id).indexing_status == IndexingStatus.ERROR


@pytest.mark.parametrize("latest", [False, True])
def test_old_replacements_use_queued_input_defaults_to_identify_the_attempt(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    latest: bool,
) -> None:
    config = PipelineConfig(app_id="pipe", workflow_id="queued", tenant_id="tenant-1", app_mode=AppMode.RAG_PIPELINE)
    entity = RagPipelineGenerateEntity(
        task_id="task",
        user_id="account-1",
        user_from=UserFrom.ACCOUNT,
        use_account_credentials=True,
        app_config=config,
        pipeline_config=config,
        workflow_execution_id="run",
        stream=False,
        files=[],
        invoke_from=InvokeFrom.PUBLISHED_PIPELINE,
        start_node_id="node",
        datasource_type="website_crawl",
        datasource_info={"url": "same"},
        dataset_id="dataset-1",
        document_id="document-1",
        original_document_id="document-1",
        batch="replacement",
        inputs={"count": 2 if latest else 1},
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
        pipeline = Pipeline(tenant_id=config.tenant_id, name="Pipeline")
        pipeline.id = config.app_id
        doc = make_document()
        doc.indexing_status = IndexingStatus.COMPLETED
        doc.completed_at = datetime(2019, 1, 1)
        session.add_all(
            [
                pipeline,
                doc,
                make_tenant(),
                make_account(),
                make_dataset(pipeline_id=pipeline.id),
                make_workflow(
                    app_id=pipeline.id,
                    workflow_id=config.workflow_id,
                    version="published",
                    workflow_type=WorkflowType.RAG_PIPELINE,
                    rag_pipeline_variables=[
                        {
                            "variable": "count",
                            "type": "number",
                            "label": "Count",
                            "required": False,
                            "default": 1,
                            "belong_to_node_id": "shared",
                        }
                    ],
                ),
            ]
        )
        versions: tuple[dict[str, object], ...] = ({"count": {"old-schema": 1}}, {}, {"count": "2"})
        markers: list[str] = []
        for day, inputs in enumerate(versions, start=1):
            log = DocumentPipelineExecutionLog(
                document_id=doc.id,
                pipeline_id=pipeline.id,
                datasource_type=entity.datasource_type,
                datasource_node_id=entity.start_node_id or "",
                datasource_info='{"url":"same"}',
                input_data=inputs,
                created_by=entity.user_id,
            )
            log.created_at = datetime(2020, 1, day)
            session.add(log)
            markers.append(log.id)
        current_log = markers[-1]

    class Knowledge:
        pipeline_generator = BaseAppGenerator()

    class Services:
        knowledge = Knowledge()

    monkeypatch.setattr(execution, "application_services", Services)
    if latest:
        with pytest.raises(ValueError, match="membership"):
            run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
    else:
        run_single_rag_pipeline_task(job.model_dump(), app, config.tenant_id)
    with sqlite_session_factory() as session:
        doc = session.get_one(Document, "document-1")
        assert doc.indexing_status == (IndexingStatus.ERROR if latest else IndexingStatus.COMPLETED)
        assert doc.pipeline_execution_log_id == (current_log if latest else None)


@pytest.mark.parametrize("running", [False, True])
def test_historical_replacement_with_ambiguous_timing_or_file_input_is_retryable(
    sqlite_session_factory: sessionmaker[Session],
    running: bool,
) -> None:
    ref = DatasetRef("tenant-1", "dataset-1").document("document-1")
    with sqlite_session_factory.begin() as session:
        doc = make_document()
        doc.indexing_status = IndexingStatus.INDEXING if running else IndexingStatus.COMPLETED
        doc.completed_at = datetime(2020, 1, 2)
        session.add_all([doc, make_dataset(), make_tenant()])
        for day in (1, 2):
            log = DocumentPipelineExecutionLog(
                document_id=doc.id,
                pipeline_id="pipe",
                datasource_type="website_crawl",
                datasource_info='{"url":"page"}',
                datasource_node_id="node",
                input_data={"file": str(day)},
                created_by="actor",
            )
            log.created_at = datetime(2020, 1, day)
            session.add(log)
    with sqlite_session_factory.begin() as session:
        marker = adopt_pipeline_delivery(
            session,
            ref,
            "pipe",
            "actor",
            "batch",
            replacement=True,
            source={"url": "page"},
            datasource_type="website_crawl",
            node_id="node",
            matches_inputs=lambda _: None,
        )
        if marker:
            SQLAlchemyDocumentRepository.stage_delivery(session, marker, {})
    if running:
        assert marker
        store = SQLAlchemyDocumentRepository(session_factory=sqlite_session_factory)
        assert not store.recover_pipeline_delivery(ref, marker)
    with sqlite_session_factory() as session:
        assert session.get_one(Document, ref.document_id).indexing_status == IndexingStatus.ERROR
        assert session.scalar(select(PipelineDelivery.id)) is None
