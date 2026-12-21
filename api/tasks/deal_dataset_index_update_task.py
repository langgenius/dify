"""Keep the existing pipeline queue and accept previously queued upgrade actions."""

from celery import shared_task

from services.knowledge.datasets.contracts import DatasetIndexAction
from tasks.deal_dataset_vector_index_task import run_dataset_index_update


@shared_task(queue="dataset")
def deal_dataset_index_update_task(dataset_id: str, action: str) -> None:
    """Only upgrade and update are handled by the pipeline worker."""
    if action in ("upgrade", DatasetIndexAction.UPDATE):
        run_dataset_index_update(dataset_id, action)
