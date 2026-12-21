"""Worker entry point for dataset vector index changes."""

import logging

from celery import shared_task

from services.knowledge.datasets.contracts import DatasetIndexAction

logger = logging.getLogger(__name__)


def run_dataset_index_update(dataset_id: str, action: str) -> None:
    """Use the original log-and-return failure policy for both workers."""
    from extensions.application_services.knowledge import build_dataset_index_update_service

    service = build_dataset_index_update_service()
    try:
        service.execute(dataset_id, action)
    except Exception:
        logger.exception("Deal dataset vector index failed for dataset %s", dataset_id)


@shared_task(queue="dataset")
def deal_dataset_vector_index_task(dataset_id: str, action: str) -> None:
    """Accept the existing classic dataset actions and ignore unknown deliveries."""
    if action in DatasetIndexAction:
        run_dataset_index_update(dataset_id, action)
