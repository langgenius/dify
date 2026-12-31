import logging
import time

import click
from celery import shared_task  # type: ignore
from sqlalchemy import select, update

from configs import dify_config
from core.db.session_factory import session_factory
from core.rag.datasource.vdb.vector_factory import Vector
from core.rag.index_processor.constant.doc_type import DocType
from core.rag.index_processor.constant.index_type import IndexStructureType, IndexTechniqueType
from core.rag.index_processor.index_processor import IndexProcessorFactory
from core.rag.models.document import AttachmentDocument, ChildDocument, Document
from models.dataset import Dataset, DocumentSegment
from models.dataset import Document as DatasetDocument
from repositories.knowledge.dataset_read_repository import get_dataset_doc_form, resolve_dataset_vector_type
from repositories.knowledge.segment_query_repository import get_segment_attachment_files, get_segment_child_chunks
from services.knowledge.datasets.contracts import DatasetIndexAction


@shared_task(queue="dataset")
def deal_dataset_index_update_task(dataset_id: str, action: str):
    """
    Bring the vector index of a knowledge pipeline dataset in line with its new index settings.

    :param dataset_id: id of the dataset whose new settings are already committed
    :param action: a ``DatasetIndexAction`` value. ``add`` (the dataset moved to High Quality) adds
        vectors and keeps what the index already holds. It expects the documents it loads to have no
        vectors yet, as after Economical indexing; where they do, a store that rejects duplicate ids,
        such as pgvector, fails their load. ``update`` (its embedding model changed) first deletes
        the dataset's whole index, also when no document is completed, enabled and unarchived.
        Other values change nothing.

    Both load the enabled segments of every completed, enabled and unarchived document, after
    marking those documents ``indexing``. Each of them then ends ``completed``, or ``error`` with
    the message when its own load failed. A dataset that is Economical again when the task starts
    gets no vectors. A missing dataset or any other failure is logged and ends the task;
    documents already marked ``indexing`` then stay ``indexing``. No database connection is held
    while vectors are embedded and written.

    Usage: deal_dataset_index_update_task.delay(dataset_id, action)
    """
    logging.info(click.style(f"Start deal dataset index update: {dataset_id}", fg="green"))
    start_at = time.perf_counter()

    with session_factory.create_session() as session:
        try:
            dataset = session.scalar(select(Dataset).where(Dataset.id == dataset_id).limit(1))

            if not dataset:
                raise Exception("Dataset not found")
            index_type = get_dataset_doc_form(dataset, session=session) or IndexStructureType.PARAGRAPH_INDEX
            index_processor = IndexProcessorFactory(index_type).init_index_processor()
            if action in (DatasetIndexAction.ADD, DatasetIndexAction.UPDATE):
                dataset_documents = session.scalars(
                    select(DatasetDocument).where(
                        DatasetDocument.dataset_id == dataset_id,
                        DatasetDocument.indexing_status == "completed",
                        DatasetDocument.enabled.is_(True),
                        DatasetDocument.archived.is_(False),
                    )
                ).all()
                # add new index
                if dataset_documents:
                    # update document status
                    dataset_documents_ids = [doc.id for doc in dataset_documents]
                    session.execute(
                        update(DatasetDocument)
                        .where(DatasetDocument.id.in_(dataset_documents_ids))
                        .values({DatasetDocument.indexing_status: "indexing"})
                    )
                    session.commit()

                    if action == DatasetIndexAction.UPDATE:
                        # replace the vectors of the previous embedding model; add keeps the collection
                        index_processor.clean(
                            dataset, None, with_keywords=False, delete_child_chunks=False, session=session
                        )

                    for dataset_document in dataset_documents:
                        # update from vector index
                        try:
                            segments = session.scalars(
                                select(DocumentSegment)
                                .where(
                                    DocumentSegment.document_id == dataset_document.id,
                                    DocumentSegment.enabled.is_(True),
                                )
                                .order_by(DocumentSegment.position.asc())
                            ).all()
                            if segments and dataset.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                                documents = []
                                multimodal_documents = []
                                upload_file_keys: dict[str, str] = {}
                                for segment in segments:
                                    document = Document(
                                        page_content=segment.content,
                                        metadata={
                                            "doc_id": segment.index_node_id,
                                            "doc_hash": segment.index_node_hash,
                                            "document_id": segment.document_id,
                                            "dataset_id": segment.dataset_id,
                                        },
                                    )
                                    if dataset_document.doc_form == IndexStructureType.PARENT_CHILD_INDEX:
                                        child_chunks = get_segment_child_chunks(segment, session=session)
                                        if child_chunks:
                                            child_documents = []
                                            for child_chunk in child_chunks:
                                                child_document = ChildDocument(
                                                    page_content=child_chunk.content,
                                                    metadata={
                                                        "doc_id": child_chunk.index_node_id,
                                                        "doc_hash": child_chunk.index_node_hash,
                                                        "document_id": segment.document_id,
                                                        "dataset_id": segment.dataset_id,
                                                    },
                                                )
                                                child_documents.append(child_document)
                                            document.children = child_documents
                                    if dataset.is_multimodal:
                                        for attachment in get_segment_attachment_files(segment, session=session):
                                            upload_file_keys[attachment.id] = attachment.key
                                            multimodal_documents.append(
                                                AttachmentDocument(
                                                    page_content=attachment.name,
                                                    metadata={
                                                        "doc_id": attachment.id,
                                                        "doc_hash": "",
                                                        "document_id": segment.document_id,
                                                        "dataset_id": segment.dataset_id,
                                                        "doc_type": DocType.IMAGE,
                                                    },
                                                )
                                            )
                                    documents.append(document)
                                # save vector index
                                # Opening the store, embedding and writing can wait for the network, so end the
                                # read transaction first. Commit again after opening: that saves a missing
                                # index_struct and ends the transaction in which Qdrant reads its collection.
                                vector_type = resolve_dataset_vector_type(
                                    dataset,
                                    session=session,
                                    vector_store=dify_config.VECTOR_STORE,
                                    whitelist_enabled=dify_config.VECTOR_STORE_WHITELIST_ENABLE is True,
                                )
                                session.commit()
                                vector = Vector(dataset, session=session, vector_type=vector_type)
                                session.commit()
                                if index_type == IndexStructureType.PARENT_CHILD_INDEX:
                                    for parent in documents:
                                        vector.create([child.to_document() for child in parent.children or []])
                                else:
                                    vector.create(documents)
                                vector.create_multimodal(multimodal_documents, upload_file_keys=upload_file_keys)
                            session.execute(
                                update(DatasetDocument)
                                .where(DatasetDocument.id == dataset_document.id)
                                .values({DatasetDocument.indexing_status: "completed"})
                            )
                            session.commit()
                        except Exception as e:
                            session.execute(
                                update(DatasetDocument)
                                .where(DatasetDocument.id == dataset_document.id)
                                .values({DatasetDocument.indexing_status: "error", DatasetDocument.error: str(e)})
                            )
                            session.commit()
                elif action == DatasetIndexAction.UPDATE:
                    # clean collection
                    index_processor.clean(
                        dataset, None, with_keywords=False, delete_child_chunks=False, session=session
                    )

            end_at = time.perf_counter()
            logging.info(
                click.style(
                    f"Deal dataset vector index: {dataset_id} latency: {end_at - start_at}",
                    fg="green",
                )
            )
        except Exception:
            logging.exception("Deal dataset vector index failed")
