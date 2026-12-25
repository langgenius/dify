import logging
import time
from collections.abc import Callable

import click
from celery import shared_task
from sqlalchemy import select, update

from core.db.session_factory import session_factory
from extensions.ext_redis import redis_client
from libs.datetime_utils import naive_utc_now
from models.dataset import DocumentSegment
from models.enums import IndexingStatus, SegmentStatus
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_doc_form
from repositories.knowledge.segments.segment_query_repository import (
    get_segment_dataset,
    get_segment_document,
)
from services.knowledge.embedding.contracts import Embeddings
from services.knowledge.entities.document import Document
from services.knowledge.indexing.adapters.index_processor import IndexProcessorFactory
from services.knowledge.indexing.adapters.index_processor_base import BaseIndexProcessor

logger = logging.getLogger(__name__)


@shared_task(queue="dataset")
def create_segment_to_index_task(segment_id: str, keywords: list[str] | None = None) -> None:
    """Resolve worker dependencies locally so only the segment ID and keywords cross the queue."""
    create_segment_to_index(
        segment_id,
        keywords,
        processor_factory=lambda form: IndexProcessorFactory(form).init_index_processor(),
        delete_marker=redis_client.delete,
    )


def create_segment_to_index(
    segment_id: str,
    keywords: list[str] | None = None,
    *,
    processor_factory: Callable[[str | None], BaseIndexProcessor],
    delete_marker: Callable[[str], object],
    embeddings: Embeddings | None = None,
) -> None:
    """Index a waiting segment with valid owners. Keywords are accepted for task compatibility.

    Record load failures on the segment. Marker deletion runs after processing or an
    invalid owner and propagates errors without reverting committed index updates.
    """
    logger.info(click.style(f"Start create segment to index: {segment_id}", fg="green"))
    from extensions.application_services.knowledge import build_index_maintenance

    start_at = time.perf_counter()

    indexing_cache_key: str | None = None
    try:
        with session_factory.create_session() as session:
            segment = session.scalar(select(DocumentSegment).where(DocumentSegment.id == segment_id).limit(1))
            if not segment:
                logger.info(click.style(f"Segment not found: {segment_id}", fg="red"))
                return

            if segment.status != SegmentStatus.WAITING:
                return

            indexing_cache_key = f"segment_{segment.id}_indexing"

            dataset = get_segment_dataset(segment, session=session)

            if not dataset:
                logger.info(click.style(f"Segment {segment.id} has no dataset, pass.", fg="cyan"))
                return

            dataset_document = get_segment_document(segment, session=session)

            if not dataset_document:
                logger.info(click.style(f"Segment {segment.id} has no document, pass.", fg="cyan"))
                return

            if (
                not dataset_document.enabled
                or dataset_document.archived
                or dataset_document.indexing_status != IndexingStatus.COMPLETED
            ):
                logger.info(click.style(f"Segment {segment.id} document status is invalid, pass.", fg="cyan"))
                return

            index_type = get_dataset_doc_form(dataset, session=session)
            # Publish an in-progress state only after the complete owner chain
            # has been validated. Early exits must leave a retryable segment in
            # WAITING rather than stranding it in INDEXING.
            session.execute(
                update(DocumentSegment)
                .where(DocumentSegment.id == segment.id)
                .values(status=SegmentStatus.INDEXING, indexing_at=naive_utc_now())
            )
            session.commit()
        document = Document(
            page_content=segment.content,
            metadata={
                "doc_id": segment.index_node_id,
                "doc_hash": segment.index_node_hash,
                "document_id": segment.document_id,
                "dataset_id": segment.dataset_id,
            },
        )

        index_processor = processor_factory(index_type)
        index_processor.load(
            dataset,
            [document],
            maintenance=build_index_maintenance(session_factory.get_session_maker(), embeddings=embeddings),
        )

        # update segment to completed
        with session_factory.get_session_maker().begin() as session:
            session.execute(
                update(DocumentSegment)
                .where(DocumentSegment.id == segment.id)
                .values(status=SegmentStatus.COMPLETED, completed_at=naive_utc_now())
            )

        end_at = time.perf_counter()
        logger.info(click.style(f"Segment created to index: {segment.id} latency: {end_at - start_at}", fg="green"))
    except Exception as e:
        logger.exception("create segment to index failed")
        if indexing_cache_key is None:
            raise
        with session_factory.get_session_maker().begin() as session:
            session.execute(
                update(DocumentSegment)
                .where(DocumentSegment.id == segment_id)
                .values(enabled=False, disabled_at=naive_utc_now(), status=SegmentStatus.ERROR, error=str(e))
            )
    finally:
        if indexing_cache_key is not None:
            delete_marker(indexing_cache_key)
