"""Async task for generating summary indexes."""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(queue="dataset_summary")
def generate_summary_index_task(dataset_id: str, document_id: str, segment_ids: list[str] | None = None):
    """
    Async generate summary index for document segments.

    Args:
        dataset_id: Dataset ID
        document_id: Document ID
        segment_ids: Optional list of specific segment IDs to process. If None, process all segments.

    Usage:
        generate_summary_index_task.delay(dataset_id, document_id)
        generate_summary_index_task.delay(dataset_id, document_id, segment_ids)
    """
    from extensions.ext_application_services import application_services

    try:
        count = application_services().knowledge.summaries.generate_document(dataset_id, document_id, segment_ids)
        logger.info("Generated %s summaries for document %s", count, document_id)
    except Exception:
        logger.exception("Failed to generate summary index for document %s", document_id)
