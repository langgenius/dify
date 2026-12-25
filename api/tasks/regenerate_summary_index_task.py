"""Task for regenerating summary indexes when dataset settings change."""

import logging

from celery import shared_task

from core.credit_usage import CreditUsageCreatedBy
from core.model_context import with_credit_usage_created_by

logger = logging.getLogger(__name__)


@shared_task(queue="dataset_summary")
@with_credit_usage_created_by(CreditUsageCreatedBy.KNOWLEDGE_INDEXING)
def regenerate_summary_index_task(
    dataset_id: str,
    regenerate_reason: str = "summary_model_changed",
    regenerate_vectors_only: bool = False,
) -> None:
    from extensions.ext_application_services import application_services

    try:
        count = application_services().knowledge.summaries.regenerate(dataset_id, vectors_only=regenerate_vectors_only)
        logger.info("Regenerated %s summaries for dataset %s (%s)", count, dataset_id, regenerate_reason)
    except Exception:
        logger.exception("Regenerate summary index failed for dataset %s", dataset_id)
