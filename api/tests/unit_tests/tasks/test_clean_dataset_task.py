import json
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

import tasks.clean_dataset_task as task_module
from core.rag.index_processor.constant.index_type import IndexStructureType
from core.workflow.file_reference import build_file_reference
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from models.dataset import (
    DatasetGraphChunkLink,
    DatasetGraphEntity,
    DatasetGraphRelation,
    Document,
    DocumentSegment,
    DocumentSegmentSummary,
    Pipeline,
)
from models.enums import CreatorUserRole, DataSourceType, ExecutionOffLoadType, WorkflowRunTriggeredFrom
from models.model import UploadFile
from models.workflow import (
    Workflow,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowType,
)
from tasks.clean_dataset_task import clean_dataset_task
from tasks.clean_document_task import _delete_document_rows_and_unreferenced_files
from tests.helpers.unit.model_factories import make_workflow
from tests.helpers.unit.services.website_crawl_fakes import worker_crawl_retention
from tests.unit_tests.repositories.knowledge.test_document_repository import _dataset, _document, _upload_file


def _record_relational_steps(monkeypatch: pytest.MonkeyPatch, steps: list[str]) -> None:
    monkeypatch.setattr(task_module, "_delete_pipeline", lambda **_kwargs: steps.append("pipeline"))
    monkeypatch.setattr(task_module, "_delete_child_chunks", lambda **_kwargs: steps.append("children"))
    monkeypatch.setattr(
        task_module,
        "_delete_segments",
        lambda **_kwargs: steps.append("segments"),
    )
    monkeypatch.setattr(
        task_module,
        "_delete_documents",
        lambda **_kwargs: steps.append("documents"),
    )
    monkeypatch.setattr(
        task_module,
        "_delete_remaining_attachments",
        lambda **_kwargs: steps.append("attachments"),
    )
    monkeypatch.setattr(
        task_module,
        "_delete_dataset_scoped_rows",
        lambda **_kwargs: steps.append("metadata"),
    )


def test_dataset_cleanup_skips_external_index_without_index_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    steps: list[str] = []
    monkeypatch.setattr(
        task_module,
        "build_website_crawl_retention_for_worker",
        worker_crawl_retention(lambda tenant_id, dataset_id: steps.append(f"crawl:{tenant_id}:{dataset_id}")),
    )
    monkeypatch.setattr(task_module, "_clean_index", lambda *_args: pytest.fail("index cleanup must be skipped"))
    _record_relational_steps(monkeypatch, steps)

    clean_dataset_task.run(
        dataset_id="dataset-1",
        tenant_id="tenant-1",
        indexing_technique=None,
        index_struct=None,
        collection_binding_id=None,
        doc_form=None,
        pipeline_id="pipeline-1",
    )

    assert steps == [
        "crawl:tenant-1:dataset-1",
        "pipeline",
        "children",
        "segments",
        "documents",
        "attachments",
        "metadata",
    ]


class _RetryScheduledError(Exception):
    pass


def test_dataset_cleanup_retry_remembers_completed_index_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cleaned_indexes: list[str] = []
    refreshed: list[str] = []
    retry_kwargs: list[dict[str, object]] = []

    @contextmanager
    def create_session() -> Generator[object]:
        yield object()

    monkeypatch.setattr(task_module.session_factory, "create_session", create_session)
    monkeypatch.setattr(task_module, "build_website_crawl_retention_for_worker", worker_crawl_retention())
    monkeypatch.setattr(task_module, "_purge_graph", lambda _session, _dataset: None)
    monkeypatch.setattr(
        task_module,
        "_clean_index",
        lambda _session, dataset, _doc_form: cleaned_indexes.append(dataset.id),
    )
    monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", refreshed.append)
    monkeypatch.setattr(task_module, "_delete_child_chunks", lambda **_kwargs: None)
    monkeypatch.setattr(
        task_module,
        "_delete_segments",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("database unavailable")),
    )

    def retry(**kwargs: object) -> None:
        retry_kwargs.append(kwargs)
        raise _RetryScheduledError

    monkeypatch.setattr(clean_dataset_task, "retry", retry)

    with pytest.raises(_RetryScheduledError):
        clean_dataset_task.run(
            dataset_id="dataset-1",
            tenant_id="tenant-1",
            indexing_technique="high_quality",
            index_struct='{"type":"paragraph"}',
            collection_binding_id="binding-1",
            doc_form="text_model",
        )

    assert cleaned_indexes == ["dataset-1"]
    assert refreshed == ["tenant-1"]
    retry_task_kwargs = retry_kwargs[0]["kwargs"]
    assert isinstance(retry_task_kwargs, dict)
    assert retry_task_kwargs["index_cleanup_done"] is True
    assert retry_task_kwargs["dataset_id"] == "dataset-1"


def test_dataset_cleanup_task_has_bounded_retry_policy() -> None:
    assert clean_dataset_task.max_retries == 3
    assert clean_dataset_task.default_retry_delay == 30
    assert clean_dataset_task.acks_late is True
    assert clean_dataset_task.reject_on_worker_lost is True


def test_dataset_cleanup_can_be_replayed_after_late_ack_redelivery(monkeypatch: pytest.MonkeyPatch) -> None:
    steps: list[str] = []
    monkeypatch.setattr(
        task_module,
        "build_website_crawl_retention_for_worker",
        worker_crawl_retention(lambda *_: steps.append("crawl")),
    )
    _record_relational_steps(monkeypatch, steps)

    for _ in range(2):
        clean_dataset_task.run(
            dataset_id="dataset-1",
            tenant_id="tenant-1",
            indexing_technique=None,
            index_struct=None,
            collection_binding_id=None,
            doc_form="text_model",
        )

    assert steps == [
        "crawl",
        "children",
        "segments",
        "documents",
        "attachments",
        "metadata",
        "crawl",
        "children",
        "segments",
        "documents",
        "attachments",
        "metadata",
    ]


@pytest.mark.parametrize(
    ("file_field", "shared"),
    [("real_file_id", False), ("related_id", False), ("reference", False), ("real_file_id", True)],
)
def test_pipeline_dataset_cleanup_removes_history_and_only_unreferenced_files(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    file_field: str,
    shared: bool,
) -> None:
    monkeypatch.setattr(task_module, "build_website_crawl_retention_for_worker", worker_crawl_retention())
    blobs = OpenDALStorage(scheme="fs", root=str(tmp_path))
    monkeypatch.setattr(task_module.storage, "storage_runner", blobs, raising=False)

    upload = _upload_file(key="uploads/pipeline-source.txt")
    offload_file = _upload_file(key="uploads/node-output.json")
    blobs.save(upload.key, b"Source")
    blobs.save(offload_file.key, b'{"text": "Extracted source"}')
    reference = build_file_reference(record_id=upload.id) if file_field == "reference" else upload.id
    source_info = {"transfer_method": "local_file", file_field: reference}
    document = _document("pipeline-document", source_type=DataSourceType.LOCAL_FILE)
    document.data_source_info = json.dumps(source_info)

    pipeline = Pipeline(tenant_id="workspace-1", name="Pipeline")
    workflow = make_workflow(
        tenant_id=pipeline.tenant_id,
        app_id=pipeline.id,
        workflow_type=WorkflowType.RAG_PIPELINE,
        graph={"nodes": [], "edges": [], "source": source_info},
    )
    pipeline.workflow_id = workflow.id
    run = WorkflowRun(
        tenant_id=pipeline.tenant_id,
        app_id=pipeline.id,
        workflow_id=workflow.id,
        type=WorkflowType.RAG_PIPELINE,
        triggered_from=WorkflowRunTriggeredFrom.RAG_PIPELINE_RUN,
        version=workflow.version,
        status=WorkflowExecutionStatus.SUCCEEDED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        inputs=json.dumps(source_info),
    )
    debug_run = replace(run, id="debug-run", triggered_from=WorkflowRunTriggeredFrom.RAG_PIPELINE_DEBUGGING)
    foreign_run = replace(run, id="foreign-run", tenant_id="workspace-2", inputs=None)
    other_run = replace(run, id="other-run", app_id="other-pipeline", inputs=None)
    node = WorkflowNodeExecutionModel(
        tenant_id=pipeline.tenant_id,
        app_id=pipeline.id,
        workflow_id=workflow.id,
        workflow_run_id=run.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.RAG_PIPELINE_RUN,
        index=1,
        node_id="extract",
        node_type="document-extractor",
        title="Extract",
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        outputs=json.dumps(source_info),
    )
    single_step = replace(
        node, id="single-step", workflow_run_id=None, triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP
    )
    foreign_node = replace(node, id="foreign-node", tenant_id=foreign_run.tenant_id, workflow_run_id=foreign_run.id)
    offload = WorkflowNodeExecutionOffload(
        tenant_id=pipeline.tenant_id,
        app_id=pipeline.id,
        node_execution_id=node.id,
        type_=ExecutionOffLoadType.OUTPUTS,
        file_id=offload_file.id,
    )
    summary = DocumentSegmentSummary(
        dataset_id=document.dataset_id, document_id=document.id, chunk_id="chunk-1", summary_content="Source summary"
    )
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                document,
                upload,
                offload_file,
                pipeline,
                workflow,
                run,
                debug_run,
                foreign_run,
                other_run,
                node,
                single_step,
                foreign_node,
                offload,
                summary,
            ]
        )
        if shared:
            other_document = _document("other-document", dataset_id="dataset-2", source_type=DataSourceType.LOCAL_FILE)
            other_document.data_source_info = document.data_source_info
            session.add_all([_dataset("dataset-2", "workspace-1"), other_document])

    for _ in range(2):
        clean_dataset_task.run(
            dataset_id="dataset-1",
            tenant_id="workspace-1",
            indexing_technique=None,
            index_struct=None,
            collection_binding_id=None,
            doc_form=None,
            pipeline_id=pipeline.id,
        )

    with sqlite_session_factory() as session:
        assert session.get(Pipeline, pipeline.id) is None
        assert session.get(Workflow, workflow.id) is None
        assert session.get(Document, document.id) is None
        assert session.get(DocumentSegmentSummary, summary.id) is None
        assert session.get(WorkflowRun, run.id) is None
        assert session.get(WorkflowRun, debug_run.id) is None
        assert session.get(WorkflowRun, foreign_run.id) is not None
        assert session.get(WorkflowRun, other_run.id) is not None
        assert session.get(WorkflowNodeExecutionModel, node.id) is None
        assert session.get(WorkflowNodeExecutionModel, single_step.id) is None
        assert session.get(WorkflowNodeExecutionModel, foreign_node.id) is not None
        assert session.get(WorkflowNodeExecutionOffload, offload.id) is None
        assert session.get(UploadFile, offload_file.id) is None
        assert (session.get(UploadFile, upload.id) is not None) is shared
    assert not blobs.exists(offload_file.key)
    assert blobs.exists(upload.key) is shared


def test_document_cleanup_storage_failure_keeps_an_unowned_blob_after_committing_metadata(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    old_image = _upload_file(key="old-indexing-image")
    document = _document("document-1", pending_file_ids=(old_image.id,))
    with sqlite_session_factory.begin() as session:
        session.add_all([_dataset("dataset-1", "workspace-1"), document, old_image])

    def fail_delete(_key: str) -> None:
        raise RuntimeError("storage unavailable")

    monkeypatch.setattr(task_module.storage, "delete", fail_delete)
    task_module._delete_documents(tenant_id="workspace-1", dataset_id="dataset-1")

    with sqlite_session_factory() as session:
        assert session.get(Document, document.id) is None
        assert session.get(UploadFile, old_image.id) is None
    assert old_image.key in caplog.text


@pytest.mark.parametrize("kind", ["single", "batch", "dataset"])
@pytest.mark.parametrize("shared", [False, True])
def test_cleanup_reclaims_answer_only_files_unless_another_dataset_references_them(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    shared: bool,
) -> None:
    deleted: list[str] = []
    monkeypatch.setattr(task_module.storage, "delete", deleted.append)
    for reference_kind in ("markdown", "canonical"):
        deleted.clear()
        dataset_id = f"dataset-1-{reference_kind}"
        shared_dataset_id = f"dataset-2-{reference_kind}"
        upload = _upload_file(key=f"uploads/qa-answer-only-{reference_kind}")
        image = (
            f"![answer](/files/{upload.id}/image-preview)"
            if reference_kind == "markdown"
            else build_file_reference(record_id=upload.id)
        )
        document_ids = (
            [f"qa-one-{reference_kind}", f"qa-two-{reference_kind}"]
            if kind == "batch"
            else [f"qa-one-{reference_kind}"]
        )
        with sqlite_session_factory.begin() as session:
            session.add_all([_dataset(dataset_id, "workspace-1"), upload])
            for document_id in document_ids:
                document = _document(document_id, dataset_id=dataset_id)
                document.doc_form = IndexStructureType.QA_INDEX
                session.add(document)
                session.add(
                    DocumentSegment(
                        tenant_id="workspace-1",
                        dataset_id=dataset_id,
                        document_id=document_id,
                        position=1,
                        content="Question",
                        answer=image,
                        word_count=1,
                        tokens=1,
                        created_by="account-1",
                    )
                )
            if shared:
                session.add_all(
                    [
                        _dataset(shared_dataset_id, "workspace-1"),
                        _document(f"shared-{reference_kind}", dataset_id=shared_dataset_id),
                        DocumentSegment(
                            tenant_id="workspace-1",
                            dataset_id=shared_dataset_id,
                            document_id=f"shared-{reference_kind}",
                            position=1,
                            content=image,
                            word_count=1,
                            tokens=1,
                            created_by="account-1",
                        ),
                    ]
                )

        if kind == "dataset":
            task_module._delete_segments(tenant_id="workspace-1", dataset_id=dataset_id)
            task_module._delete_documents(tenant_id="workspace-1", dataset_id=dataset_id)
        else:
            _delete_document_rows_and_unreferenced_files(
                tenant_id="workspace-1",
                dataset_id=dataset_id,
                document_ids=document_ids,
                file_ids=(),
            )

        with sqlite_session_factory() as session:
            for document_id in document_ids:
                assert session.get(Document, document_id) is None
            assert (session.get(UploadFile, upload.id) is not None) is shared
        assert deleted == ([] if shared else [upload.key])


class TestGraphCleanup:
    """The graph must not outlive the dataset it describes."""

    @staticmethod
    def _persist_graph(
        session_maker: sessionmaker[Session],
        *,
        dataset_id: str,
        tenant_id: str,
    ) -> None:
        source = DatasetGraphEntity(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            name="acme",
            display_name="Acme",
            entity_type="ORGANIZATION",
        )
        target = DatasetGraphEntity(
            tenant_id=tenant_id,
            dataset_id=dataset_id,
            name="globex",
            display_name="Globex",
            entity_type="ORGANIZATION",
        )
        with session_maker.begin() as session:
            session.add_all([source, target])
            session.flush()
            relation = DatasetGraphRelation(
                tenant_id=tenant_id,
                dataset_id=dataset_id,
                source_entity_id=source.id,
                target_entity_id=target.id,
                predicate="acquired",
            )
            session.add(relation)
            session.flush()
            session.add(
                DatasetGraphChunkLink(
                    tenant_id=tenant_id,
                    dataset_id=dataset_id,
                    document_id=str(uuid.uuid4()),
                    index_node_id="node-1",
                    entity_id=source.id,
                )
            )

    @staticmethod
    def _graph_row_count(session_maker: sessionmaker[Session], dataset_id: str) -> int:
        with session_maker() as session:
            return sum(
                len(
                    session.scalars(select(model).where(model.dataset_id == dataset_id)).all()  # type: ignore[attr-defined]
                )
                for model in (DatasetGraphChunkLink, DatasetGraphRelation, DatasetGraphEntity)
            )

    def test_graph_rows_are_purged_with_the_dataset(
        self,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # The dataset row and its graph settings are already gone when this task
        # runs, so the purge cannot rely on the settings guards used elsewhere.
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        self._persist_graph(sqlite_session_factory, dataset_id=dataset_id, tenant_id=tenant_id)
        monkeypatch.setattr(task_module, "build_website_crawl_retention_for_worker", worker_crawl_retention())
        monkeypatch.setattr(task_module, "_clean_index", lambda *_args: None)
        monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)
        _record_relational_steps(monkeypatch, [])

        clean_dataset_task.run(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique="high_quality",
            index_struct=None,
            collection_binding_id="binding-1",
            doc_form="text_model",
        )

        assert self._graph_row_count(sqlite_session_factory, dataset_id) == 0

    def test_graph_rows_are_purged_even_when_vector_cleanup_fails(
        self,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # A failing index cleanup stops the task until a retry gets past it; the
        # graph is purged first so it cannot outlive its dataset in the meantime.
        dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        self._persist_graph(sqlite_session_factory, dataset_id=dataset_id, tenant_id=tenant_id)
        monkeypatch.setattr(task_module, "build_website_crawl_retention_for_worker", worker_crawl_retention())
        monkeypatch.setattr(
            task_module,
            "_clean_index",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("vector cleanup failed")),
        )
        monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)
        monkeypatch.setattr(clean_dataset_task, "retry", lambda *, exc, **_kwargs: (_ for _ in ()).throw(exc))

        with pytest.raises(RuntimeError, match="vector cleanup failed"):
            clean_dataset_task.run(
                dataset_id=dataset_id,
                tenant_id=tenant_id,
                indexing_technique="high_quality",
                index_struct=None,
                collection_binding_id="binding-1",
                doc_form="text_model",
            )

        assert self._graph_row_count(sqlite_session_factory, dataset_id) == 0

    def test_another_datasets_graph_is_left_alone(
        self,
        sqlite_session_factory: sessionmaker[Session],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        dataset_id = str(uuid.uuid4())
        other_dataset_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        self._persist_graph(sqlite_session_factory, dataset_id=dataset_id, tenant_id=tenant_id)
        self._persist_graph(sqlite_session_factory, dataset_id=other_dataset_id, tenant_id=tenant_id)
        monkeypatch.setattr(task_module, "build_website_crawl_retention_for_worker", worker_crawl_retention())
        monkeypatch.setattr(task_module, "_clean_index", lambda *_args: None)
        monkeypatch.setattr(task_module, "schedule_billing_vector_space_refresh", lambda _tenant_id: None)
        _record_relational_steps(monkeypatch, [])

        clean_dataset_task.run(
            dataset_id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique="high_quality",
            index_struct=None,
            collection_binding_id="binding-1",
            doc_form="text_model",
        )

        assert self._graph_row_count(sqlite_session_factory, other_dataset_id) == 4
