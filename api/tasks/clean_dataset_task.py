import logging
import time
from collections.abc import Sequence
from contextlib import suppress
from itertools import batched
from uuid import UUID

import click
from celery import shared_task
from sqlalchemy import ColumnElement, delete, exists, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from core.db.session_factory import session_factory
from core.rag.index_processor.index_processor_factory import IndexProcessorFactory
from core.tools.utils.web_reader_tool import get_image_upload_file_ids
from core.workflow.file_reference import build_file_reference
from extensions.ext_storage import storage
from models import WorkflowType
from models.dataset import (
    AppDatasetJoin,
    Dataset,
    DatasetMetadata,
    DatasetMetadataBinding,
    DatasetProcessRule,
    DatasetQuery,
    Document,
    DocumentPipelineExecutionLog,
    DocumentSegment,
    DocumentSegmentSummary,
    Pipeline,
    SegmentAttachmentBinding,
)
from models.model import MessageFile, UploadFile
from models.workflow import (
    Workflow,
    WorkflowDraftVariableFile,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowRun,
)
from repositories.factory import DifyAPIRepositoryFactory
from services.app_storage_cleanup_service import cleanup_workflow_execution_storage
from services.dataset_storage_cleanup_service import cleanup_dataset_crawl_cache
from tasks.refresh_billing_vector_space_task import schedule_billing_vector_space_refresh

logger = logging.getLogger(__name__)
_BATCH_SIZE = 500


def _delete_pipeline(*, tenant_id: str, pipeline_id: str) -> None:
    """Close a deleted dataset's pipeline and clear history before reclaiming its uploads."""
    with session_factory.create_session() as session, session.begin():
        session.execute(delete(Pipeline).where(Pipeline.tenant_id == tenant_id, Pipeline.id == pipeline_id))
        session.execute(
            delete(Workflow).where(
                Workflow.tenant_id == tenant_id,
                Workflow.app_id == pipeline_id,
                Workflow.type == WorkflowType.RAG_PIPELINE,
            )
        )

    # Storage lookup rows must survive a failed deletion so the task can retry.
    cleanup_workflow_execution_storage(tenant_id, pipeline_id)
    sessions = session_factory.get_session_maker()
    nodes = DifyAPIRepositoryFactory.create_api_workflow_node_execution_repository(sessions)
    runs = DifyAPIRepositoryFactory.create_api_workflow_run_repository(sessions)
    nodes.delete_executions_by_app(tenant_id=tenant_id, app_id=pipeline_id, batch_size=_BATCH_SIZE)
    runs.delete_runs_by_app(tenant_id=tenant_id, app_id=pipeline_id, batch_size=_BATCH_SIZE)


def _source_file_is_referenced(session: Session, upload: UploadFile) -> bool:
    """Keep uploads referenced by remaining documents, attachments, or workflow history."""
    references: tuple[str, ...] = (upload.id, upload.key)
    references += (
        build_file_reference(record_id=upload.id),
        build_file_reference(record_id=upload.id, storage_key=upload.key),
    )
    tenant_id = upload.tenant_id

    def contains_reference(
        *columns: InstrumentedAttribute[str] | InstrumentedAttribute[str | None],
    ) -> ColumnElement[bool]:
        return or_(*(column.contains(ref, autoescape=True) for column in columns for ref in references if ref))

    return bool(
        session.scalar(
            select(
                or_(
                    exists().where(Document.tenant_id == tenant_id, contains_reference(Document.data_source_info)),
                    exists().where(
                        DocumentSegment.tenant_id == tenant_id,
                        contains_reference(DocumentSegment.content, DocumentSegment.answer),
                    ),
                    exists().where(SegmentAttachmentBinding.attachment_id == upload.id),
                    exists().where(MessageFile.upload_file_id == upload.id),
                    exists().where(WorkflowDraftVariableFile.upload_file_id == upload.id),
                    exists().where(WorkflowNodeExecutionOffload.file_id == upload.id),
                    exists().where(
                        Workflow.tenant_id == tenant_id,
                        contains_reference(Workflow.graph, Workflow._rag_pipeline_variables),
                    ),
                    exists().where(
                        WorkflowRun.tenant_id == tenant_id,
                        contains_reference(WorkflowRun.graph, WorkflowRun.inputs, WorkflowRun.outputs),
                    ),
                    exists().where(
                        WorkflowNodeExecutionModel.tenant_id == tenant_id,
                        contains_reference(
                            WorkflowNodeExecutionModel.inputs,
                            WorkflowNodeExecutionModel.process_data,
                            WorkflowNodeExecutionModel.outputs,
                            WorkflowNodeExecutionModel.execution_metadata,
                        ),
                    ),
                )
            )
        )
    )


def _delete_document_source_files(session: Session, *, tenant_id: str, documents: Sequence[Document]) -> None:
    """Reclaim owned source files after flushing the removed documents and their references.

    Keep file rows until their object deletion succeeds so a rolled-back batch can retry.
    """
    from services.dataset_service import DocumentService

    file_ids: set[str] = set()
    for document in documents:
        file_id = DocumentService.get_document_upload_file_id(document)
        if file_id:
            # Persisted source payloads can contain invalid historical file references.
            with suppress(ValueError):
                file_ids.add(str(UUID(file_id)))
    session.flush()
    for batch in batched(sorted(file_ids), _BATCH_SIZE):
        files = session.scalars(
            select(UploadFile)
            .where(UploadFile.tenant_id == tenant_id, UploadFile.id.in_(batch))
            .order_by(UploadFile.id)
            .with_for_update()
        ).all()
        for upload in files:
            if not _source_file_is_referenced(session, upload):
                with suppress(FileNotFoundError):
                    storage.delete(upload.key)
                session.delete(upload)


@shared_task(queue="dataset", bind=True, max_retries=3)
def clean_dataset_task(
    self,
    dataset_id: str,
    tenant_id: str,
    indexing_technique: str | None,
    index_struct: str | None,
    collection_binding_id: str | None,
    doc_form: str,
    pipeline_id: str | None = None,
):
    """
    Clean dataset when dataset deleted.
    :param dataset_id: dataset id
    :param tenant_id: tenant id
    :param indexing_technique: indexing technique
    :param index_struct: index struct dict
    :param collection_binding_id: collection binding id
    :param doc_form: dataset form

    Usage: clean_dataset_task.delay(dataset_id, tenant_id, indexing_technique, index_struct)
    """
    logger.info(click.style(f"Start clean dataset when dataset deleted: {dataset_id}", fg="green"))
    start_at = time.perf_counter()
    vector_cleanup_succeeded = False

    cleanup_dataset_crawl_cache(tenant_id, dataset_id)

    with session_factory.create_session() as session:
        try:
            if pipeline_id:
                _delete_pipeline(tenant_id=tenant_id, pipeline_id=pipeline_id)

            dataset = Dataset(
                id=dataset_id,
                tenant_id=tenant_id,
                indexing_technique=indexing_technique,
                index_struct=index_struct,
                collection_binding_id=collection_binding_id,
            )
            documents = session.scalars(
                select(Document).where(Document.tenant_id == tenant_id, Document.dataset_id == dataset_id)
            ).all()
            segments = session.scalars(
                select(DocumentSegment).where(
                    DocumentSegment.tenant_id == tenant_id, DocumentSegment.dataset_id == dataset_id
                )
            ).all()
            # Use JOIN to fetch attachments with bindings in a single query
            attachments_with_bindings = session.execute(
                select(SegmentAttachmentBinding, UploadFile)
                .join(UploadFile, UploadFile.id == SegmentAttachmentBinding.attachment_id)
                .where(
                    SegmentAttachmentBinding.tenant_id == tenant_id,
                    SegmentAttachmentBinding.dataset_id == dataset_id,
                )
            ).all()

            # Enhanced validation: Check if doc_form is None, empty string, or contains only whitespace
            # This ensures all invalid doc_form values are properly handled
            if doc_form is None or (isinstance(doc_form, str) and not doc_form.strip()):
                # Use default paragraph index type for empty/invalid datasets to enable vector database cleanup
                from core.rag.index_processor.constant.index_type import IndexStructureType

                doc_form = IndexStructureType.PARAGRAPH_INDEX
                logger.info(
                    click.style(
                        f"Invalid doc_form detected, using default index type for cleanup: {doc_form}",
                        fg="yellow",
                    )
                )

            # Add exception handling around IndexProcessorFactory.clean() to prevent single point of failure
            # This ensures Document/Segment deletion can continue even if vector database cleanup fails
            try:
                index_processor = IndexProcessorFactory(doc_form).init_index_processor()
                index_processor.clean(dataset, None, with_keywords=True, delete_child_chunks=True, session=session)
                vector_cleanup_succeeded = True
                logger.info(click.style(f"Successfully cleaned vector database for dataset: {dataset_id}", fg="green"))
            except Exception:
                logger.exception(click.style(f"Failed to clean vector database for dataset {dataset_id}", fg="red"))
                # Continue with document and segment deletion even if vector cleanup fails
                logger.info(
                    click.style(f"Continuing with document and segment deletion for dataset: {dataset_id}", fg="yellow")
                )

            if documents is None or len(documents) == 0:
                logger.info(click.style(f"No documents found for dataset: {dataset_id}", fg="green"))
            else:
                logger.info(click.style(f"Cleaning documents for dataset: {dataset_id}", fg="green"))

                session.execute(
                    delete(DocumentPipelineExecutionLog).where(
                        DocumentPipelineExecutionLog.document_id.in_([document.id for document in documents])
                    )
                )
                for document in documents:
                    session.delete(document)

                segment_ids = [segment.id for segment in segments]
                for segment in segments:
                    image_upload_file_ids = get_image_upload_file_ids(segment.content)
                    image_files = session.scalars(
                        select(UploadFile).where(UploadFile.id.in_(image_upload_file_ids))
                    ).all()
                    for image_file in image_files:
                        if image_file is None:
                            continue
                        try:
                            storage.delete(image_file.key)
                        except Exception:
                            logger.exception(
                                "Delete image_files failed when storage deleted, \
                                              image_upload_file_is: %s",
                                image_file.id,
                            )
                    stmt = delete(UploadFile).where(UploadFile.id.in_(image_upload_file_ids))
                    session.execute(stmt)

                segment_delete_stmt = delete(DocumentSegment).where(DocumentSegment.id.in_(segment_ids))
                session.execute(segment_delete_stmt)
            # delete segment attachments
            if attachments_with_bindings:
                attachment_ids = [attachment_file.id for _, attachment_file in attachments_with_bindings]
                binding_ids = [binding.id for binding, _ in attachments_with_bindings]
                for binding, attachment_file in attachments_with_bindings:
                    try:
                        storage.delete(attachment_file.key)
                    except Exception:
                        logger.exception(
                            "Delete attachment_file failed when storage deleted, \
                                            attachment_file_id: %s",
                            binding.attachment_id,
                        )
                attachment_file_delete_stmt = delete(UploadFile).where(UploadFile.id.in_(attachment_ids))
                session.execute(attachment_file_delete_stmt)

                binding_delete_stmt = delete(SegmentAttachmentBinding).where(
                    SegmentAttachmentBinding.id.in_(binding_ids)
                )
                session.execute(binding_delete_stmt)

            session.execute(delete(DatasetProcessRule).where(DatasetProcessRule.dataset_id == dataset_id))
            session.execute(delete(DatasetQuery).where(DatasetQuery.dataset_id == dataset_id))
            session.execute(delete(AppDatasetJoin).where(AppDatasetJoin.dataset_id == dataset_id))
            # delete dataset metadata
            session.execute(delete(DatasetMetadata).where(DatasetMetadata.dataset_id == dataset_id))
            session.execute(delete(DatasetMetadataBinding).where(DatasetMetadataBinding.dataset_id == dataset_id))
            session.execute(delete(DocumentSegmentSummary).where(DocumentSegmentSummary.dataset_id == dataset_id))
            if documents:
                _delete_document_source_files(session, tenant_id=tenant_id, documents=documents)

            session.commit()
            if vector_cleanup_succeeded:
                schedule_billing_vector_space_refresh(dataset.tenant_id)
            end_at = time.perf_counter()
            logger.info(
                click.style(
                    f"Cleaned dataset when dataset deleted: {dataset_id} latency: {end_at - start_at}",
                    fg="green",
                )
            )
        except Exception as error:
            # Add rollback to prevent dirty session state in case of exceptions
            # This ensures the database session is properly cleaned up
            try:
                session.rollback()
                logger.info(click.style(f"Rolled back database session for dataset: {dataset_id}", fg="yellow"))
            except Exception:
                logger.exception("Failed to rollback database session")

            logger.exception("Cleaned dataset when dataset deleted failed")
            if pipeline_id:
                raise self.retry(exc=error, countdown=30) from error
        finally:
            # Explicitly close the session for test expectations and safety
            try:
                session.close()
            except Exception:
                logger.exception("Failed to close database session")
