import logging
import time

import click
from celery import shared_task
from sqlalchemy import select, update

from core.db.session_factory import session_factory
from extensions.ext_redis import redis_client
from models.dataset import DocumentSegment
from models.enums import SegmentStatus
from repositories.knowledge.segments.segment_query_repository import get_segment_dataset, get_segment_document
from services.knowledge.indexing.adapters.index_processor import IndexProcessorFactory

logger = logging.getLogger(__name__)


@shared_task(queue="dataset")
def disable_segment_from_index_task(segment_id: str):
    """
    Async disable segment from index
    :param segment_id:

    Usage: disable_segment_from_index_task.delay(segment_id)
    """
    logger.info(click.style(f"Start disable segment from index: {segment_id}", fg="green"))
    start_at = time.perf_counter()

    indexing_cache_key: str | None = None
    try:
        with session_factory.create_session() as session:
            segment = session.scalar(select(DocumentSegment).where(DocumentSegment.id == segment_id).limit(1))
            if not segment:
                logger.info(click.style(f"Segment not found: {segment_id}", fg="red"))
                return

            if segment.status != SegmentStatus.COMPLETED:
                logger.info(click.style(f"Segment is not completed, disable is not allowed: {segment_id}", fg="red"))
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
                or dataset_document.indexing_status != "completed"
            ):
                logger.info(click.style(f"Segment {segment.id} document status is invalid, pass.", fg="cyan"))
                return

            index_type = dataset_document.doc_form
            from extensions.application_services.knowledge import build_index_maintenance

            index_processor = IndexProcessorFactory(index_type).init_index_processor()
            assert segment.index_node_id
        index_processor.clean(
            dataset,
            [segment.index_node_id],
            maintenance=build_index_maintenance(session_factory.get_session_maker()),
        )

        # Disable summary index for this segment
        from extensions.ext_application_services import application_services

        try:
            application_services().knowledge.summaries.disable_summaries_for_segments(
                dataset=dataset,
                segment_ids=[segment.id],
                disabled_by=segment.disabled_by,
            )
        except Exception:
            logger.warning("Failed to disable summary for segment %s", segment.id, exc_info=True)

        end_at = time.perf_counter()
        logger.info(
            click.style(
                f"Segment removed from index: {segment.id} latency: {end_at - start_at}",
                fg="green",
            )
        )
    except Exception:
        logger.exception("remove segment from index failed")
        if indexing_cache_key is None:
            raise
        with session_factory.get_session_maker().begin() as session:
            session.execute(update(DocumentSegment).where(DocumentSegment.id == segment_id).values(enabled=True))
    finally:
        if indexing_cache_key is not None:
            redis_client.delete(indexing_cache_key)
