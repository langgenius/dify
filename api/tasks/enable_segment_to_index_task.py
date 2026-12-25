"""Celery entry point for enabling a single completed segment."""

from celery import shared_task


@shared_task(queue="dataset")
def enable_segment_to_index_task(segment_id: str) -> None:
    """Resolve the segment owner from storage and publish the existing segment."""
    from extensions.ext_application_services import application_services

    application_services().knowledge.segment_index.enable_single(segment_id)
